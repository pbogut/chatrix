"""Exercise Help's report dialog on a disposable account and desktop."""
import gzip
import json
import os
import re
import threading
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def reports(alice, root, until):
    def help_page():
        alice.xdo("key", "ctrl+comma")
        alice.press_button("Help & About")
        alice.button_bounds("Copy versions")

    def report_status(message):
        until(message, lambda: message in alice.accessible_controls("--status"))

    def restart(endpoint, enabled=True):
        alice.xdo("key", "alt+F4")
        assert alice.app.wait(timeout=15) == 0
        config = {"bug_report_endpoint_url":endpoint, "feedback":{
            "existing_issues_url":"https://example.org/bugs", "new_issue_url":"https://example.org/bugs/new"}}
        if not enabled:
            config["setting_defaults"] = {"UIFeature.feedback":False}
        (alice.config / "config.json").write_text(json.dumps(config))
        alice.start()
        alice.see("Encrypted", left=440)
        if endpoint == "local" or not enabled:
            alice.press_button("Account menu")
            alice.button_bounds("All settings")
            assert "Feedback" not in json.loads(alice.accessible_controls())
            alice.xdo("key", "Escape")
        help_page()

    alice.send("MarshMarigold")
    alice.see("MarshMarigold", left=440)
    alice.press_button("Account menu")
    assert "Feedback" not in json.loads(alice.accessible_controls())
    alice.xdo("key", "Escape")
    help_page()
    alice.see("Homeserver")
    assert not any(w["text"] == "Debug" for w in alice.words())
    restart("local")
    alice.press_button("Debug logs")
    alice.button_bounds("Download logs")
    assert "Send logs" not in json.loads(alice.accessible_controls())
    alice.press_button("Download logs")
    alice.pick_file(None, save=True)
    report_status("Cancelled")
    alice.press_button("Download logs")
    path = root / "workshop.log.gz"
    alice.pick_file(path, save=True)
    report_status("Diagnostic log saved")
    log = gzip.decompress(path.read_bytes()).decode()
    for value in ("Chatrix ", "Matrix crypto ", "matrix_sdk::http_client:"):
        assert value in log, f"missing {value} in downloaded log"
    assert re.search(r"^Sync: (online|syncing)$", log, re.M)
    identity = alice.session()["session"]
    assert all(value not in log for value in ("MarshMarigold", identity["user_id"], identity["access_token"], identity["device_id"]))
    print("PASS: with local reporting enabled, cancelled a native save and then opened the saved gzip log. It contained SDK warning locations and omitted the message and session identifiers.", flush=True)

    posts = []
    release = threading.Event()
    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            assert self.path == "/reports" and not self.headers.get("Authorization")
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            message = BytesParser(policy=policy.default).parsebytes(
                b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + raw)
            posts.append({p.get_param("name", header="content-disposition"): p.get_payload(decode=True)
                          for p in message.iter_parts()})
            if len(posts) == 1:
                assert release.wait(15)
            code, body = (403, {"errcode":"REJECTED", "error":"Fixture rejection", "policy_url":origin + "/policy"}
                          ) if len(posts) == 1 else (200, {"report_url":origin + "/reports/accepted"})
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Receiver) as server:
        origin = f"http://127.0.0.1:{server.server_port}"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        opener = root / "xdg-open"
        opened = root / "report-link"
        opener.write_text('#!/bin/sh\necho "$1" > "$CHATRIX_REPORT_LINK"\n')
        opener.chmod(0o700)
        alice.env.update(PATH=str(root) + os.pathsep + alice.env["PATH"], CHATRIX_REPORT_LINK=str(opened))
        restart(origin + "/reports", enabled=False)
        alice.press_button("Debug logs")
        alice.button_bounds("Send logs")
        assert not posts
        print("PASS: local reporting and UIFeature.feedback=false hid Feedback. Help still offered the configured diagnostic actions.", flush=True)
        restart(origin + "/reports")
        alice.press_button("Debug logs")
        alice.press_button("Back to Help")
        alice.press_button("Debug logs")
        alice.press_button("Send logs")
        report_status("describe what happened")
        assert not posts
        alice.click("URL", dy=28)
        alice.xdo("type", "https://example.org/issues/7")
        alice.click("context", dy=28)
        alice.xdo("type", "Window stutter")
        alice.press_button("Send logs")
        try:
            until("first diagnostic submission", lambda: len(posts) == 1, 8)
            assert not json.loads(alice.accessible_controls("--tabs"))
            for name in ("Back to Help", "Download logs", "Working…"):
                assert alice.accessible_controls("--can-press", name).strip() == "false", name
        finally:
            release.set()
        report_status("Fixture rejection")
        alice.press_button("Reporting policy")
        until("collector policy", lambda: opened.exists() and opened.read_text().strip() == origin + "/policy")
        alice.press_button("Send logs")
        report_status("Report sent")
        assert "Back to settings" in json.loads(alice.accessible_controls("--focused"))
        assert [name for name, active, *_ in json.loads(alice.accessible_controls("--tabs")) if active] == ["Help & About"]
        assert len(posts) == 2
        for post in posts:
            assert post["app"] == b"chatrix" and post["version"]
            assert post["text"].decode() == "Window stutter\n\nIssue: https://example.org/issues/7"
            log = gzip.decompress(post["compressed-log"]).decode()
            assert "Recent warnings" in log and identity["access_token"] not in log
        alice.press_button("Back to settings")
        alice.button_bounds("My profile")
        alice.press_button("Back to chat")
        alice.send("/rageshake Wobbly text")
        alice.see("Wobbly")
        assert not json.loads(alice.accessible_controls("--tabs"))
        alice.click("chat")
        alice.see("MarshMarigold", left=440)
        assert len(posts) == 2
        alice.send("/bugreport Missing thumbnail")
        alice.see("thumbnail")
        alice.click("Send", buttons=True)
        alice.see("accepted")
        alice.click("Close")
        alice.see("MarshMarigold", left=440)
        assert len(posts) == 3 and posts[2]["text"] == b"Missing thumbnail"
        print("PASS: /rageshake prefilled a report and cancelled without a request. /bugreport sent its description only after confirmation and returned to the encrypted chat.", flush=True)
        alice.type_message("PetuniaDraft")
        alice.press_button("Account menu")
        alice.button_bounds("Feedback")
        assert alice.accessible_controls("--focus-if-present", "Feedback").strip() == "focused"
        until("Feedback focused", lambda: "Feedback" in json.loads(alice.accessible_controls("--focused")))
        alice.xdo("key", "Return")
        alice.button_bounds("You may contact me: off")
        assert not json.loads(alice.accessible_controls("--tabs"))
        for action, suffix in (("Existing issues", ""), ("New issue", "/new")):
            alice.press_button(action)
            until(action, lambda: opened.read_text().strip() == "https://example.org/bugs" + suffix)
        alice.press_button("Debug logs")
        alice.button_bounds("Send logs")
        alice.press_button("Back to Feedback")
        alice.press_button("Cancel")
        assert len(posts) == 3
        alice.see("PetuniaDraft", left=440)
        for count, contact in enumerate(("no", "yes"), 4):
            alice.press_button("Account menu")
            alice.press_button("Feedback")
            x, y, w, _ = alice.button_bounds("You may contact me: off")
            # The disclosure above the textarea also contains the word "comment".
            alice.xdo("mousemove", "--window", alice.window, x + w // 2, y - 45, "click", 1)
            alice.xdo("type", "Menu feedback " + contact)
            alice.see("Menu")
            if contact == "yes":
                alice.press_button("You may contact me: off")
                alice.button_bounds("You may contact me: on")
            alice.press_button("Send feedback")
            alice.see("Thank")
            alice.press_button("Close")
            alice.see("PetuniaDraft", left=440)
            assert len(posts) == count
            post = posts[-1]
            assert set(post) == {"label", "app", "version", "text", "can_contact", "platform", "user_id"}, post.keys()
            assert post["label"] == b"feedback" and post["app"] == b"chatrix" and post["version"]
            assert post["text"] == ("Menu feedback " + contact).encode() and post["can_contact"] == contact.encode()
            assert post["platform"] == b"linux" and post["user_id"] == identity["user_id"].encode()
        print("PASS: Enter opened Feedback. Both issue links used the deployment URLs. Cancel sent nothing. Feedback sent the comment and disclosed identity without logs, with contact off by default and on by request. The draft survived.", flush=True)
        server.shutdown()
    print("PASS: cancel and empty submission sent nothing. The collector rejected one report with a policy link; retry sent the same context, URL and compressed log without a Matrix credential.", flush=True)

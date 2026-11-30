"""Disposable SMS delegate and Chatrix phone verification journey."""
import json
import secrets
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen


def serve():
    sessions = {}
    class Delegate(BaseHTTPRequestHandler):
        def respond(self, status, data):
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path.endswith("/msisdn/requestToken") and body["country"] == "GB":
                sid, code = secrets.token_hex(8), str(100000 + secrets.randbelow(900000))
                sessions[sid] = (body["client_secret"], code, "44" + body["phone_number"].removeprefix("0"), False)
                Path("/tmp/fixture-sms").write_text(code)
                return self.respond(200, {"sid": sid})
            if self.path.endswith("/msisdn/submitToken"):
                session = sessions.get(body["sid"])
                if session and session[:2] == (body["client_secret"], body["token"]):
                    sessions[body["sid"]] = (*session[:3], True)
                    return self.respond(200, {"success": True})
                return self.respond(200, {"success": False})
            self.respond(400, {"error": "unsupported request"})

        def do_GET(self):
            url = urlsplit(self.path)
            query = parse_qs(url.query)
            session = sessions.get(query["sid"][0])
            if url.path.endswith("/getValidated3pid") and session and session[3] and query["client_secret"][0] == session[0]:
                return self.respond(200, {"medium": "msisdn", "address": session[2], "validated_at": int(time.time() * 1000)})
            self.respond(400, {"error": "not verified"})

        def log_message(self, *_):
            pass

    HTTPServer(("127.0.0.1", 8764), Delegate).serve_forever()


def run(app, server, until, container):
    import subprocess
    login = {"type": "m.login.password", "identifier": {"type": "m.id.user", "user": app.name},
             "password": "chatrix-test-password"}
    with urlopen(Request(server + "/_matrix/client/v3/login", json.dumps(login).encode(),
                         {"Content-Type": "application/json"})) as response:
        observer = json.load(response)
    assert observer["device_id"] != app.session()["session"]["device_id"]
    def numbers():
        request = Request(server + "/_matrix/client/v3/account/3pid", headers={"Authorization": "Bearer " + observer["access_token"]})
        with urlopen(request) as response:
            return [row["address"] for row in json.load(response)["threepids"] if row["medium"] == "msisdn"]
    def open_numbers():
        app.xdo("key", "ctrl+comma")
        app.see("pairing")
        app.click("profile", buttons=True)
        app.click("Phone", buttons=True)
    open_numbers()
    app.click("Country", 28)
    app.xdo("type", "GB")
    app.click("National", 28)
    app.xdo("type", "07700900123")
    app.click("Add", buttons=True)
    app.see("Verification")
    code = subprocess.check_output(["docker", "exec", container, "cat", "/tmp/fixture-sms"], text=True)
    for submitted in ("000000", code):
        app.click("Verification", 28)
        app.xdo("key", "ctrl+a")
        app.xdo("type", submitted)
        app.click("Current", 28)
        app.xdo("type", "chatrix-test-password")
        app.click("Continue", buttons=True)
        if submitted != code:
            app.see("rejected")
            assert numbers() == []
    until("verified number in Matrix account", lambda: numbers() == ["447700900123"])
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("Encrypted")
    open_numbers()
    app.click("Remove", buttons=True)
    app.click("Cancel", buttons=True)
    assert numbers() == ["447700900123"]
    app.click("Remove", buttons=True)
    app.click("Confirm", buttons=True)
    until("removed phone number", lambda: not numbers())
    print("PASS: the SMS delegate rejected an incorrect code. The verified phone number survived restart, cancelling removal kept it, and confirming removal cleared it on Synapse.", flush=True)


if __name__ == "__main__" and sys.argv[1:] == ["--delegate"]:
    serve()

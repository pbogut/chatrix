"""Exercise identity server consent with Synapse OpenID and a local HTTPS directory."""
import json
import secrets
import ssl
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def create_tls_certificate(root):
    def openssl(*args):
        subprocess.run(["openssl", *args], cwd=root, check=True, capture_output=True)
    openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=Chatrix fixture CA",
            "-keyout", "ca.key", "-out", "ca.pem", "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign", "-addext", "subjectKeyIdentifier=hash")
    openssl("req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=localhost", "-keyout", "server.key", "-out", "server.csr")
    (root / "extensions").write_text("subjectAltName=IP:127.0.0.1\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n"
                                     "authorityKeyIdentifier=keyid:always\nsubjectKeyIdentifier=hash\n")
    openssl("x509", "-req", "-in", "server.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial",
            "-days", "1", "-extfile", "extensions", "-out", "server.pem")


def run(app, root, server, until):
    create_tls_certificate(root)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.env["SSL_CERT_FILE"] = str(root / "ca.pem")
    app.start()
    app.login()
    session = app.session()["session"]
    account_data = server + "/_matrix/client/v3/user/" + session["user_id"] + "/account_data/"
    headers = {"Authorization":"Bearer " + session["access_token"], "Content-Type":"application/json"}
    def get(kind):
        try:
            with urlopen(Request(account_data + kind, headers=headers)) as response:
                return json.load(response)
        except HTTPError as error:
            if error.code == 404:
                return {}
            raise
    existing = {"accepted":["https://other.example/policy"], "custom":1}
    with urlopen(Request(account_data + "m.accepted_terms", json.dumps(existing).encode(), headers, method="PUT")):
        pass

    registrations = []
    agreements = []
    token = secrets.token_hex(16)
    version = None
    class Directory(BaseHTTPRequestHandler):
        def reply(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            auth = self.headers.get("Authorization")
            if self.path.endswith("/v2") and auth is None:
                return self.reply(200, {})
            if self.path.endswith("/terms") and auth is None:
                if version is None:
                    return self.reply(404, {})
                return self.reply(200, {"policies":{"privacy":{"version":version, "en":{
                    "name":"Directory policy", "url":base + "/privacy/" + version}}}})
            if self.path.endswith("/account") and auth == "Bearer " + token:
                return self.reply(200, {"user_id":registrations[-1]})
            self.reply(403, {})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            auth = self.headers.get("Authorization")
            if self.path.endswith("/account/register") and auth is None:
                assert body["access_token"] != session["access_token"]
                assert body["matrix_server_name"] == "chatrix.test" and body["expires_in"] > 0
                url = server + "/_matrix/federation/v1/openid/userinfo?" + urlencode({"access_token":body["access_token"]})
                with urlopen(url) as response:
                    registrations.append(json.load(response)["sub"])
                return self.reply(200, {"token":token})
            if self.path.endswith("/terms") and auth == "Bearer " + token:
                agreements.append(body["user_accepts"])
                return self.reply(200, {})
            self.reply(403, {})

        def log_message(self, *_):
            pass

    def check(address):
        app.click("address", 27)
        app.xdo("key", "ctrl+a")
        app.xdo("type", address)
        app.press_button("Check server")
    with ThreadingHTTPServer(("127.0.0.1", 0), Directory) as directory:
        base = f"https://127.0.0.1:{directory.server_port}"
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(root / "server.pem", root / "server.key")
        directory.socket = tls.wrap_socket(directory.socket, server_side=True)
        thread = Thread(target=directory.serve_forever, daemon=True)
        thread.start()
        try:
            app.type_message("Snowdrop")
            app.xdo("key", "ctrl+comma")
            app.press_button("Security & Privacy")
            app.press_button("Discovery")
            check(base.replace("https:", "http:"))
            app.see("HTTPS")
            check(base)
            app.see("publishes")
            app.press_button("Cancel")
            assert not registrations and not get("m.identity_server")
            version = "1.0"
            check(base)
            app.see("policy", buttons=True)
            version = "2.0"
            app.press_button("Agree and connect")
            app.see("again")
            assert not registrations and not agreements
            app.press_button("Cancel")
            check(base)
            app.press_button("Agree and connect")
            until("new directory saved", lambda: get("m.identity_server").get("base_url") == base)
            assert registrations == [session["user_id"]] and agreements == [[base + "/privacy/2.0"]]
            assert get("m.accepted_terms") == {**existing, "accepted":existing["accepted"] + agreements[0]}
            app.press_button("Back to Security & Privacy")
            app.press_button("Back to chat")
            app.see("Snowdrop", left=440)
        finally:
            directory.shutdown()
            thread.join()
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.start()
    app.see("Snowdrop", left=440)
    app.xdo("key", "ctrl+comma")
    app.press_button("Security & Privacy")
    app.press_button("Discovery")
    host = base.split("://")[1]
    until("saved identity server displayed after restart", lambda: any(host in w["text"] for w in app.words()))
    print("PASS: cancelling shared no identity, changed terms required a new review, and the approved HTTPS directory verified the Matrix OpenID token. The directory and room draft survived restart.", flush=True)

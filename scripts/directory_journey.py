"""Exercise identity server consent with Synapse OpenID and a local HTTPS directory."""
import base64
import hashlib
import ipaddress
import json
import os
import secrets
import ssl
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def create_tls_certificate(root, address="127.0.0.1"):
    def openssl(*args):
        subprocess.run(["openssl", *args], cwd=root, check=True, capture_output=True)
    openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=Chatrix fixture CA",
            "-keyout", "ca.key", "-out", "ca.pem", "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign", "-addext", "subjectKeyIdentifier=hash")
    openssl("req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=localhost", "-keyout", "server.key", "-out", "server.csr")
    (root / "extensions").write_text(f"subjectAltName=IP:{address}\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n"
                                     "authorityKeyIdentifier=keyid:always\nsubjectKeyIdentifier=hash\n")
    openssl("x509", "-req", "-in", "server.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial",
            "-days", "1", "-extfile", "extensions", "-out", "server.pem")


def run(app, root, server, until):
    container = os.environ["CHATRIX_TEST_CONTAINER"]
    gateway = str(ipaddress.IPv4Address(subprocess.check_output(
        ["docker", "inspect", "-f", "{{.NetworkSettings.Networks.bridge.Gateway}}", container], text=True).strip()))
    create_tls_certificate(root, gateway)
    # The homeserver also uses HTTPS when it relays an unbind request.
    subprocess.run(["docker", "cp", root / "ca.pem", container + ":/usr/local/share/ca-certificates/directory.crt"], check=True)
    subprocess.run(["docker", "exec", "-u", "0", container, "update-ca-certificates"], check=True, capture_output=True)
    subprocess.run(["docker", "exec", container, "python", "-c",
                    "import sys; open('/data/homeserver.yaml','a').write('\\nip_range_whitelist: ['+sys.argv[1]+']\\n')",
                    gateway], check=True)
    subprocess.run(["docker", "restart", container], check=True, capture_output=True)
    server = "http://" + subprocess.check_output(["docker", "port", container, "8008/tcp"], text=True).strip()
    subprocess.run(["curl", "--retry-all-errors", "--retry", "25", "--retry-delay", "1", "-fsS",
                    server + "/_matrix/client/versions"], check=True, capture_output=True)
    app.xdo("key", "alt+F4")
    assert app.app.wait(timeout=15) == 0
    app.env["SSL_CERT_FILE"] = str(root / "ca.pem")
    app.start()
    app.login(server=server)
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
    pepper = secrets.token_hex(8)
    lookups = []
    def hashed(value):
        return base64.urlsafe_b64encode(hashlib.sha256(f"{value} {pepper}".encode()).digest()).decode().rstrip("=")
    published = {"first@chatrix.test email":session["user_id"], "second@chatrix.test email":"@other:chatrix.test"}
    removals = []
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
            if self.path.endswith("/hash_details") and auth == "Bearer " + token:
                return self.reply(200, {"algorithms":["none", "sha256"], "lookup_pepper":pepper})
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
            if self.path.endswith("/lookup") and auth == "Bearer " + token:
                lookups.append(body)
                return self.reply(200, {"mappings":{hashed(key):mxid for key, mxid in published.items()}})
            if self.path.endswith("/3pid/unbind") and auth and auth.startswith("X-Matrix "):
                assert body["mxid"] == session["user_id"]
                key = body["threepid"]["address"] + " " + body["threepid"]["medium"]
                assert published[key] == session["user_id"]
                removals.append(key)
                del published[key]
                return self.reply(200, {})
            self.reply(403, {})

        def log_message(self, *_):
            pass

    def check(address):
        app.click("address", 27)
        app.xdo("key", "ctrl+a")
        app.xdo("type", address)
        app.press_button("Check server")
    with ThreadingHTTPServer((gateway, 0), Directory) as directory:
        base = f"https://{gateway}:{directory.server_port}"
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
            app.press_button("Check address sharing")
            app.press_button("Cancel")
            assert not lookups and len(registrations) == 1
            app.press_button("Check address sharing")
            app.press_button("Agree and check sharing")
            app.see("Shared")
            controls = json.loads(app.accessible_controls())
            assert set(name for name in controls if name.startswith("Stop sharing ")) == {"Stop sharing first@chatrix.test"}
            app.see("Not")
            assert len(lookups) == 1 and lookups[0]["algorithm"] == "sha256" and lookups[0]["pepper"] == pepper
            assert set(lookups[0]["addresses"]) == {hashed("first@chatrix.test email"), hashed("second@chatrix.test email"),
                                                   hashed("447700900101 msisdn")}
            print("PASS: Discovery distinguished the account's published email, another user's mapping and an unpublished phone. The lookup sent only salted hashes after consent.", flush=True)
            app.press_button("Stop sharing first@chatrix.test")
            app.press_button("Cancel")
            assert not removals
            app.press_button("Stop sharing first@chatrix.test")
            app.press_button("Confirm stop sharing")
            until("homeserver revoked the email binding", lambda: removals == ["first@chatrix.test email"])
            with urlopen(Request(server + "/_matrix/client/v3/account/3pid", headers=headers)) as response:
                assert len(json.load(response)["threepids"]) == 3
            print("PASS: cancelling kept the directory entry. Confirming removed the selected mapping through Synapse and kept all account identifiers.", flush=True)
            app.press_button("Back to Security & Privacy")
            app.press_button("Back to chat")
            app.see("Snowdrop", left=440)
            app.xdo("key", "alt+F4")
            assert app.app.wait(timeout=15) == 0
            app.start()
            app.see("Snowdrop", left=440)
            app.xdo("key", "ctrl+comma")
            app.press_button("Security & Privacy")
            app.press_button("Discovery")
            app.press_button("Check address sharing")
            app.press_button("Agree and check sharing")
            until("restored directory used for lookup", lambda: len(lookups) == 2)
            app.see("Not")
            assert not any(name.startswith("Stop sharing ") for name in json.loads(app.accessible_controls()))
        finally:
            directory.shutdown()
            thread.join()
    print("PASS: cancelling shared no identity, changed terms required a new review, and the approved HTTPS directory verified the Matrix OpenID token. The directory and room draft survived restart.", flush=True)

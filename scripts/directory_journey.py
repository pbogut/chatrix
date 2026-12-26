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
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote, urlencode, urlsplit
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
    verifications = {}
    deliveries = []
    email_invitations = []
    reviewing, release = Event(), Event()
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
            if self.path.startswith("/email-link/"):
                for entry in verifications.values():
                    if entry["proof"] == self.path and entry["medium"] == "email":
                        entry["verified"] = True
                        return self.reply(200, {})
                return self.reply(404, {})
            if self.path.endswith("/v2") and auth is None:
                return self.reply(200, {})
            if self.path.endswith("/terms") and auth is None:
                reviewing.set()
                assert release.wait(12)
                if version is None:
                    return self.reply(404, {})
                return self.reply(200, {"policies":{"privacy":{"version":version, "en":{
                    "name":"Directory policy", "url":base + "/privacy/" + version}}}})
            if self.path.endswith("/account") and auth == "Bearer " + token:
                return self.reply(200, {"user_id":registrations[-1]})
            path = urlsplit(self.path)
            if path.path.endswith("/hash_details") and (auth == "Bearer " + token
                    or parse_qs(path.query).get("access_token") == [token]):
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
            if self.path.endswith("/store-invite") and auth == "Bearer " + token:
                email_invitations.append(body)
                return self.reply(200, {"token":"garden-invitation-" + str(len(email_invitations)), "display_name":"Guest",
                                       "public_key":base64.b64encode(secrets.token_bytes(32)).decode().rstrip("=")})
            if self.path.endswith("/requestToken") and auth == "Bearer " + token:
                medium = self.path.split("/")[-2]
                if medium == "email":
                    address = body["email"]
                    proof = "/email-link/" + secrets.token_hex(12)
                else:
                    assert medium == "msisdn" and body["country"] == "GB" and body["phone_number"] == "+447700900101"
                    address = body["phone_number"][1:]
                    proof = str(100000 + secrets.randbelow(900000))
                sid = secrets.token_hex(12)
                verifications[sid] = {"medium":medium, "address":address, "secret":body["client_secret"],
                                      "proof":proof, "verified":False}
                deliveries.append((address, proof))
                return self.reply(200, {"sid":sid})
            if self.path.endswith("/validate/msisdn/submitToken") and auth == "Bearer " + token:
                entry = verifications[body["sid"]]
                assert entry["medium"] == "msisdn" and entry["secret"] == body["client_secret"]
                entry["verified"] = entry["proof"] == body["token"]
                return self.reply(200, {"success":entry["verified"]})
            if self.path.endswith("/3pid/bind") and auth == "Bearer " + token:
                entry = verifications[body["sid"]]
                assert entry["secret"] == body["client_secret"] and body["mxid"] == session["user_id"]
                if not entry["verified"]:
                    return self.reply(403, {"errcode":"M_THREEPID_AUTH_FAILED", "error":"Follow the verification link first"})
                published[entry["address"] + " " + entry["medium"]] = body["mxid"]
                return self.reply(200, {"medium":entry["medium"], "address":entry["address"], "mxid":body["mxid"]})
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

    def cancel_review():
        assert not json.loads(app.accessible_controls("--tabs"))
        app.press_button("Cancel")
        app.button_bounds("Check server")
        assert [name for name, selected, *_ in json.loads(app.accessible_controls("--tabs")) if selected] == ["Security & Privacy"]
        until("Discovery back button focused", lambda: "Back to Security & Privacy" in json.loads(app.accessible_controls("--focused")))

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
            assert reviewing.wait(6)
            app.press_button("Sessions")
            app.button_bounds("Refresh sessions")
            release.set()
            app.button_bounds("Device details for Chatrix")
            app.press_button("Security & Privacy")
            app.press_button("Discovery")
            app.button_bounds("Check server")
            reviewing.clear()
            release.clear()
            check(base)
            assert reviewing.wait(6)
            app.press_button("Appearance")
            app.press_button("Security & Privacy")
            app.press_button("Discovery")
            # Queue a local validation behind the held command. Seeing its
            # result proves the backend has delivered the first review too.
            check(base.replace("https:", "http:"))
            release.set()
            app.see("HTTPS")
            app.button_bounds("Check server")
            assert "Connect without terms" not in json.loads(app.accessible_controls())
            print("PASS: Sessions opened during a directory lookup. A late reply during a fresh Discovery visit left the new validation error and editor intact.", flush=True)
            check(base)
            app.see("publishes")
            cancel_review()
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
            app.button_bounds("Confirm stop sharing")
            cancel_review()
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
            app.press_button("Share first@chatrix.test")
            app.button_bounds("Request verification")
            cancel_review()
            assert not deliveries
            app.press_button("Share first@chatrix.test")
            app.press_button("Request verification")
            app.press_button("Publish address")
            app.see("yet")
            assert deliveries[-1][0] == "first@chatrix.test" and "first@chatrix.test email" not in published
            # Follow the one-time link delivered by the fixture's email service.
            with urlopen(base + deliveries[-1][1], context=ssl.create_default_context(cafile=root / "ca.pem")):
                pass
            app.press_button("Publish address")
            until("email available to other directory users", lambda: published.get("first@chatrix.test email") == session["user_id"])
            app.press_button("Share 447700900101")
            app.click("Country", 28)
            app.xdo("type", "GB")
            app.press_button("Request verification")
            until("SMS code entry", lambda: "Publish address" in json.loads(app.accessible_controls()))
            assert deliveries[-1][0] == "447700900101"
            for code in ("000000", deliveries[-1][1]):
                x, y, width, _ = json.loads(app.accessible_controls("--bounds", "Publish address"))
                app.xdo("mousemove", "--window", app.window, x + width // 2, y - 24, "click", 1)
                app.xdo("key", "ctrl+a")
                app.xdo("type", code)
                app.press_button("Publish address")
                if code == "000000":
                    app.see("rejected")
                    assert "447700900101 msisdn" not in published
            until("phone available in the directory", lambda: published.get("447700900101 msisdn") == session["user_id"])
            app.press_button("Stop sharing 447700900101")
            app.press_button("Confirm stop sharing")
            until("only the phone mapping removed", lambda: "447700900101 msisdn" not in published)
            assert published == {"first@chatrix.test email":session["user_id"], "second@chatrix.test email":"@other:chatrix.test"}
            print("PASS: published an email after following its link and a phone after entering its SMS code. Revoking the phone kept both email listings.", flush=True)
            app.press_button("Back to Security & Privacy")
            app.press_button("Back to chat")
            workshop = app.selected()
            payload = json.dumps({"name":"Potting shed", "preset":"private_chat"}).encode()
            with urlopen(Request(server + "/_matrix/client/v3/createRoom", payload, headers)) as response:
                garden = json.load(response)["room_id"]
            app.all_rooms()
            app.press_button("Potting shed")
            until("new invitation room opened", lambda: app.selected() == garden)
            # A disconnected account must opt in before using the deployment default.
            with urlopen(Request(account_data + "m.identity_server", json.dumps({"base_url":None, "custom":1}).encode(),
                                 headers, method="PUT")):
                pass
            app.xdo("key", "alt+F4")
            assert app.app.wait(timeout=15) == 0
            config_file = app.config / "config.json"
            config = json.loads(config_file.read_text()) if config_file.exists() else {}
            config["default_server_config"] = {"m.homeserver":{"base_url":server}, "m.identity_server":{"base_url":base}}
            config_file.write_text(json.dumps(config))
            app.start()
            app.see("Potting")
            counts = len(registrations), len(lookups)
            app.type_message("/invite guest@chatrix.test", left=440)
            def review_invite():
                app.press_button("Send message")
                app.see("guest@chatrix.test")
                app.see("default")
            review_invite()
            app.press_button("Cancel")
            app.see("/invite", left=440)
            assert counts == (len(registrations), len(lookups)) and not email_invitations
            assert get("m.identity_server") == {"base_url":None, "custom":1}
            review_invite()
            app.press_button("Agree and invite")
            app.see("sent")
            assert get("m.identity_server") == {"base_url":base, "custom":1}
            assert len(email_invitations) == 1
            invite = email_invitations[0]
            assert invite["room_id"] == garden and invite["address"] == "guest@chatrix.test" and invite["medium"] == "email"
            endpoint = "rooms/" + quote(garden, safe="") + "/state/m.room.third_party_invite/garden-invitation-1"
            with urlopen(Request(server + "/_matrix/client/v3/" + endpoint, headers=headers)) as response:
                assert json.load(response)["display_name"] == "Guest"
            app.press_button("Close")
            until("sent invitation cleared the composer", lambda: not any(
                "/invite" in word["text"] for word in app.words() if int(word["left"]) >= 440))
            app.click("Encrypted", left=70, right=438)
            app.see("Snowdrop", left=440)
            assert app.selected() == workshop
            print("PASS: cancelling an email invitation kept the default directory disconnected. Agree and invite connected it, delivered the address to that directory, and created a third-party invitation in the chosen room. The workshop draft survived.", flush=True)

            def open_room_invite():
                row = app.see("Potting", left=70, right=438)
                app.xdo("mousemove", "--window", app.window, int(row["left"]) + 4, int(row["top"]) + 4, "click", 3)
                app.press_button("Invite to Potting shed")
                app.click("Name", left=70, right=438)
                app.xdo("type", "orchid@chatrix.test")
            open_room_invite()
            counts = len(registrations), len(lookups)
            app.press_button("Review email invitation")
            app.button_bounds("Agree and invite")
            app.see("orchid@chatrix.test")
            app.press_button("Cancel")
            app.button_bounds("Review email invitation")
            assert counts == (len(registrations), len(lookups)) and len(email_invitations) == 1
            app.press_button("Review email invitation")
            app.press_button("Agree and invite")
            app.see("sent")
            app.press_button("Close")
            assert len(email_invitations) == 2
            assert email_invitations[-1]["room_id"] == garden and email_invitations[-1]["address"] == "orchid@chatrix.test"
            assert app.selected() == workshop
            app.see("Snowdrop", left=440)
            print("PASS: the room menu invited Orchid to Potting shed while the encrypted workshop stayed open. Cancel sent nothing and confirmation kept Snowdrop in the composer.", flush=True)

            app.xdo("key", "alt+F4")
            assert app.app.wait(timeout=15) == 0
            config.setdefault("setting_defaults", {})["UIFeature.identityServer"] = False
            config_file.write_text(json.dumps(config))
            app.start()
            app.see("Snowdrop", left=440)
            open_room_invite()
            app.see("disabled", left=70, right=438)
            assert "Review email invitation" not in json.loads(app.accessible_controls())
            app.xdo("key", "ctrl+a", "type", "@bob:chatrix.test")
            app.button_bounds("Send invitation")
            x, y, w, h = app.button_bounds("Close", 70, 438)
            app.xdo("mousemove", "--window", app.window, x + w // 2, y + h // 2, "click", 1)
            app.click("Potting", left=70, right=438)
            app.button_bounds("Room info: Potting shed")
            app.type_room_draft("/invite blocked@chatrix.test")
            app.press_button("Send message")
            app.see("disabled", left=440)
            assert len(email_invitations) == 2
            assert get("m.identity_server") == {"base_url":base, "custom":1}
            print("PASS: UIFeature.identityServer=false blocked email invites in the form and composer. Matrix ID invites remained available and the directory stayed connected.", flush=True)
        finally:
            release.set()
            directory.shutdown()
            thread.join()
    print("PASS: cancelling shared no identity, changed terms required a new review, and the approved HTTPS directory verified the Matrix OpenID token. The directory and room draft survived restart.", flush=True)

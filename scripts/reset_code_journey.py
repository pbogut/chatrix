"""Use Synapse's emailed link behind a disposable code verification service."""
import json
from urllib.request import Request, urlopen

from room_loading_journey import matrix_proxy


def code_service(server, cleanup, verify_reset):
    verification = {}
    attempts, writes = [], []

    def intercept(path, body):
        if path.endswith("/account/password/email/requestToken"):
            request = Request(server + path, body, {"Content-Type":"application/json"})
            with urlopen(request, timeout=10) as response:
                token = json.load(response)
            fields = json.loads(body)
            verification.update(sid=token["sid"], client_secret=fields["client_secret"], email=fields["email"])
            return 200, {**token, "submit_url":proxy + "/verify-code"}
        if path == "/verify-code":
            fields = json.loads(body)
            assert fields.keys() == {"sid", "client_secret", "token"}
            assert all(fields[k] == verification[k] for k in ("sid", "client_secret"))
            attempts.append(fields["token"])
            accepted = fields["token"] == "538142" and attempts.count("538142") == 1
            if accepted:
                verify_reset(verification["email"])
            return 200, {"success":accepted}
        if path.endswith("/account/password"):
            writes.append(json.loads(body).get("logout_devices", True))
            if len(writes) == 1:
                return {"errcode":"M_FORBIDDEN", "error":"Retry password change"}

    proxy = matrix_proxy(server, cleanup, intercept)
    return proxy, attempts, writes

"""Create a space and encrypted room for two disposable local Synapse accounts."""
import json
import sys
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

server, alice, bob, password = sys.argv[1:]
assert urlparse(server).hostname in ("127.0.0.1", "localhost")


def api(method, path, data=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = json.dumps(data).encode() if data is not None else None
    req = Request(server + "/_matrix/client/v3/" + path, body, headers, method=method)
    with urlopen(req, timeout=30) as response:
        return json.load(response)


def login(name):
    return api("POST", "login", {"type": "m.login.password", "identifier": {
        "type": "m.id.user", "user": name}, "password": password})


a, b = login(alice), login(bob)
tokens = a["access_token"], b["access_token"]
room = api("POST", "createRoom", {"name": "Encrypted workshop", "invite": [b["user_id"]],
           "initial_state": [{"type": "m.room.encryption", "state_key": "",
                              "content": {"algorithm": "m.megolm.v1.aes-sha2"}}]}, tokens[0])["room_id"]
api("POST", "join/" + quote(room, safe=""), {}, tokens[1])
space = api("POST", "createRoom", {"name": "Lab", "creation_content": {"type": "m.space"}}, tokens[0])["room_id"]
api("PUT", "rooms/" + quote(space, safe="") + "/state/m.space.child/" + quote(room, safe=""),
    {"via": [a["user_id"].split(":", 1)[1]]}, tokens[0])
outside = api("POST", "createRoom", {"name": "Outside space"}, tokens[0])["room_id"]
for i in range(65):
    body = "Beginning" if i == 0 else "Newest" if i == 64 else f"Archive entry {i}"
    api("PUT", "rooms/" + quote(outside, safe="") + f"/send/m.room.message/seed-{i}",
        {"msgtype": "m.text", "body": body}, tokens[0])
for token in tokens:
    api("POST", "logout", {}, token)
print(room)

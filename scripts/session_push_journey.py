"""Use a second device's real Synapse HTTP pusher without delivering pushes."""
import json
from urllib.request import Request, urlopen

from room_loading_journey import matrix_proxy
from session_record_journey import account_data


def run(alice, server, new_session, until, cleanup):
    writes = []
    def intercept(path, body):
        if path.endswith("/pushers/set"):
            writes.append(json.loads(body)["pushkey"])
            if len(writes) == 1:
                return {"errcode": "M_UNKNOWN_TOKEN", "error": "Refresh the token"}
    alice.login(server=matrix_proxy(server, cleanup, intercept))
    fern = new_session("Fern")
    device = fern["device_id"]
    enabled = "org.matrix.msc3881.enabled"
    local = "org.matrix.msc3890.local_notification_settings." + device
    account_data(server, fern, local, {"is_silenced": True, "extra": 7})

    def push(body=None):
        url = server + "/_matrix/client/v3/pushers"
        request = Request(url if body is None else url + "/set",
                          data=None if body is None else json.dumps(body).encode(),
                          headers={"Authorization": "Bearer " + fern["access_token"],
                                   "Content-Type": "application/json"})
        with urlopen(request, timeout=10) as response:
            return json.load(response)

    def status():
        pusher, = push()["pushers"]
        assert pusher["org.matrix.msc3881.device_id"] == device
        return pusher

    registration = {"app_id": "test.chatrix", "kind": "http", "pushkey": "leaf",
                    "app_display_name": "Garden", "device_display_name": "Fern", "lang": "en",
                    "data": {"url": "https://example.invalid/_matrix/push/v1/notify"}}
    push(registration)
    alice.open_settings()
    alice.press_button("Sessions")
    alice.press_button("Device details for Fern")
    alice.button_bounds("Session notifications: on")
    first = alice.session()["session"]
    assert first.get("refresh_token")
    alice.press_button("Session notifications: on")
    until("token refreshed", lambda: alice.session()["session"]["access_token"] != first["access_token"])
    until("write stopped after token refresh", lambda: "Session refreshed" in alice.accessible_controls("--status"))
    assert writes == ["leaf"] and status()[enabled]
    print("PASS: after token refresh the SDK did not replay the old registration.", flush=True)

    # A concurrent change to an unrelated field must survive both writes.
    push({**registration, "app_display_name": "Orchard", "data": {**registration["data"], "extra": 23}})
    before = status()
    assert before[enabled] and before["data"]["extra"] == 23
    alice.press_button("Session notifications: on")
    alice.button_bounds("Session notifications: off")
    assert status() == {**before, enabled: False}
    alice.press_button("Back to settings")
    alice.press_button("Sessions")
    alice.press_button("Device details for Fern")
    alice.press_button("Session notifications: off")
    alice.button_bounds("Session notifications: on")
    assert status() == before
    assert account_data(server, fern, local) == {"is_silenced": True, "extra": 7}
    print("PASS: toggling Fern's HTTP pusher preserved its device ID, fresh app name, gateway data and separate desktop mute.", flush=True)

    push({"app_id": registration["app_id"], "pushkey": "leaf", "kind": None})
    push({**registration, "pushkey": "bud", enabled: False})
    replacement = status()
    alice.press_button("Session notifications: on")
    until("stale push destination rejected", lambda: "destination changed" in alice.accessible_controls("--status"))
    assert status() == replacement
    alice.press_button("Refresh sessions")
    alice.press_button("Session notifications: off")
    alice.button_bounds("Session notifications: on")
    assert status() == {**replacement, enabled: True}
    print("PASS: replacing the push key required Refresh before the new destination could be enabled.", flush=True)

    push({**registration, "pushkey": "petal", enabled: False})
    both = push()["pushers"]
    assert len(both) == 2
    alice.press_button("Session notifications: on")
    until("ambiguous registration rejected", lambda: "multiple push destinations" in alice.accessible_controls("--status"))
    assert push()["pushers"] == both
    alice.press_button("Refresh sessions")
    until("no ambiguous switch", lambda: "multiple push destinations" in alice.accessible_controls("--status")
          and "Session notifications:" not in alice.accessible_controls())
    for key in ("bud", "petal"):
        push({"app_id": registration["app_id"], "pushkey": key, "kind": None})
    alice.press_button("Refresh sessions")
    alice.button_bounds("Session notifications: off")
    with urlopen(Request(server + "/_matrix/client/v3/logout", b"{}",
                         {"Authorization": "Bearer " + fern["access_token"], "Content-Type": "application/json"})):
        pass
    alice.press_button("Session notifications: off")
    until("signed-out receiver rejected", lambda: "has signed out" in alice.accessible_controls("--status"))
    assert account_data(server, alice.session()["session"], local) == {"is_silenced": True, "extra": 7}
    print("PASS: two push registrations disabled the switch. Signing out Fern before a desktop change kept its account data intact.", flush=True)

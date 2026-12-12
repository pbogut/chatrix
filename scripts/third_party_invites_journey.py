"""Exercise unclaimed identity-server invitations in the open People panel."""
import json
import os
from urllib.parse import quote
from urllib.request import Request, urlopen


def run(app, server, until):
    base = server + "/_matrix/client/v3/rooms/" + quote(app.selected(), safe="") + "/state/"
    headers = {"Authorization": "Bearer " + app.session()["session"]["access_token"],
               "Content-Type": "application/json"}
    def state(key, value=None):
        body = json.dumps(value).encode() if value is not None else None
        with urlopen(Request(base + key, body, headers, method="PUT" if body else "GET")) as response:
            return json.load(response)

    def statuses():
        return set(json.loads(app.accessible_controls("--status")))

    endpoint = "m.room.third_party_invite/"
    invite = {"display_name":"Orchid", "key_validity_url":"https://example.org/valid",
              "public_key":"AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"}
    state(endpoint + "incomplete", {"display_name":"Incomplete"})
    state(endpoint + "garden", invite)
    until("only complete invitations counted", lambda: "21 Members" in statuses())
    x, y, _, h = app.button_bounds("Invite", 800, 1120)
    app.xdo("mousemove", "--window", app.window, x - 60, y + h // 2, "click", 1, "type", "orch")
    until("filtered third-party invitation", lambda: {"Orchid: Invited", "Results: 1"} <= statuses())
    app.focus_button("View invitation: Orchid")
    app.xdo("key", "Return")
    app.button_bounds("Revoke invite")
    assert "Invited by alice" in statuses()
    app.run("import", "-window", app.window, os.environ["CHATRIX_TEST_ARTIFACTS"] + "/third-party-invite.png")
    app.press_button("Back to People")
    app.press_button("View invitation: Orchid")
    app.button_bounds("Revoke invite")
    levels = state("m.room.power_levels")
    state("m.room.power_levels", {**levels, "kick":100})
    until("lost permission to revoke", lambda: "Revoke invite" not in json.loads(app.accessible_controls()))
    assert "Invited by alice" in statuses()
    state("m.room.power_levels", levels)
    app.button_bounds("Revoke invite")
    state(endpoint + "garden", {**invite, "display_name":"Orchard"})
    app.button_bounds("View invitation: Orchard")
    assert "Revoke invite" not in json.loads(app.accessible_controls())
    app.press_button("View invitation: Orchard")
    app.press_button("Revoke invite")
    until("only the chosen token was cleared", lambda: state(endpoint + "garden") == {})
    assert state(endpoint + "incomplete") == {"display_name":"Incomplete"}
    until("revoked invitation left the filtered list", lambda: "No matches" in statuses())
    print("PASS: People filtered an outstanding third-party invite, showed the inviter and followed live permissions. Replacement closed the old review. Revoking the new invite cleared only its state.", flush=True)
